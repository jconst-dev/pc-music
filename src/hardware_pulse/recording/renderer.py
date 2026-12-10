"""Offline rendering of a recorded session to WAV.

Uses a *separate* FluidSynth instance (``FluidSynthPCM``, no audio driver) and,
for the ``processed`` variant, a separate ``PCMProcessor``/``StatefulEffects``
chain, so the live engine is never touched. Output is written block by block
through ``IncrementalWavWriter`` (bounded memory, atomic publish, cancellable).

Honesty notes (also stored in the export report):

* the live DSP is driven by telemetry-smoothed controls that are not journaled;
  the ``processed`` variant uses one constant ``AudioControls`` snapshot, so it
  is an approximation of the live chain, not a replay of it;
* ``dry`` = FluidSynth output scaled by master volume, no effects;
* stems are offline renders of one line each (dry or processed separately),
  not independent captures of the live PCM mix.
"""

from __future__ import annotations

import bisect
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from hardware_pulse.recording.model import Note, SessionModel
from hardware_pulse.recording.wavio import IncrementalWavWriter

PERCUSSION_CHANNEL = 9
VARIANTS = ("dry", "processed")
TAIL_SECONDS = 3.0
SILENCE_THRESHOLD = 1e-4


class RenderCancelled(Exception):
    pass


@dataclass(slots=True)
class RenderReport:
    variant: str
    fmt: str
    sample_rate: int
    channels: int
    notes_rendered: int = 0
    notes_excluded: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0
    wall_seconds: float = 0.0
    speed_factor: float = 0.0
    peak: float = 0.0
    clipped_samples: int = 0
    tail_seconds: float = 0.0
    roles: list[str] = field(default_factory=list)
    approximations: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.__slots__}


class TempoMap:
    """beat -> seconds from the model's (beat, bpm) list, relative to ``origin``."""

    def __init__(self, tempo: list[tuple[float, float]], origin: float) -> None:
        points = sorted(tempo) or [(origin, 120.0)]
        if points[0][0] > origin:
            points.insert(0, (origin, points[0][1]))
        self.beats = [b for b, _ in points]
        self.bpm = [bpm for _, bpm in points]
        self.seconds = [0.0] * len(points)
        acc = 0.0
        for i in range(1, len(points)):
            acc += (self.beats[i] - self.beats[i - 1]) * 60.0 / self.bpm[i - 1]
            self.seconds[i] = acc
        # shift so that `origin` is t = 0
        self._offset = self._raw(origin)

    def _raw(self, beat: float) -> float:
        i = max(0, bisect.bisect_right(self.beats, beat) - 1)
        return self.seconds[i] + (beat - self.beats[i]) * 60.0 / self.bpm[i]

    def time(self, beat: float) -> float:
        return self._raw(beat) - self._offset


def select_notes(
    model: SessionModel, mode: str, roles: list[str] | None
) -> tuple[list[Note], dict[str, int]]:
    excluded: dict[str, int] = {}
    chosen = []
    for note in model.notes:
        if roles is not None and note.role not in roles:
            continue
        if mode == "performance" and note.status in {
            "dropped",
            "suppressed",
            "planned_only",
            "outside_window",
        }:
            excluded[note.status] = excluded.get(note.status, 0) + 1
            continue
        chosen.append(note)
    return chosen, excluded


def build_timeline(notes: list[Note], mode: str, tempo: TempoMap, sample_rate: int) -> list[tuple]:
    """(frame, order, kind, channel, a, b). Order: program < cc < bend < off < on."""
    events: list[tuple] = []
    state: dict[int, tuple] = {}
    for note in sorted(notes, key=lambda n: (n.beat, n.channel, n.pitch)):
        start = tempo.time(note.beat)
        end_beat = note.performed_end() if mode == "performance" else note.end
        frame_on = round(start * sample_rate)
        frame_off = max(frame_on + 1, round(tempo.time(end_beat) * sample_rate))
        ch = note.channel
        signature = (note.bank, note.program, note.volume, note.pan, note.expression)
        if state.get(ch) != signature:
            state[ch] = signature
            if ch != PERCUSSION_CHANNEL and note.program is not None:
                events.append((frame_on, 0, "program", ch, note.program, note.bank))
            events.append((frame_on, 1, "cc", ch, 7, note.volume))
            events.append((frame_on, 1, "cc", ch, 10, note.pan))
            events.append((frame_on, 1, "cc", ch, 11, note.expression))
        resets: dict[tuple, int] = {}
        for point in note.controls:
            beat = note.beat + float(point["offset_beats"])
            if beat >= end_beat:
                continue
            frame = round(tempo.time(beat) * sample_rate)
            if point["kind"] == "pitch_bend":
                events.append((frame, 2, "bend", ch, int(point["value"]), 0))
                resets[("bend", None)] = 0
            else:
                controller = int(point["controller"])
                events.append((frame, 1, "cc", ch, controller, int(point["value"])))
                from hardware_pulse.music.controls import RESET_VALUES

                resets[("cc", controller)] = RESET_VALUES[controller]
        events.append((frame_on, 4, "on", ch, note.pitch, note.velocity))
        events.append((frame_off, 3, "off", ch, note.pitch, 0))
        for (kind, controller), value in resets.items():
            if kind == "bend":
                events.append((frame_off, 2, "bend", ch, 0, 0))
            else:
                events.append((frame_off, 1, "cc", ch, controller, value))
    events.sort(key=lambda e: (e[0], e[1]))
    return events


def render_session(
    model: SessionModel,
    output: Path,
    *,
    soundfont: Path,
    sample_rate: int = 48_000,
    channels: int = 2,
    fmt: str = "pcm24",
    variant: str = "dry",
    mode: str = "performance",
    roles: list[str] | None = None,
    master_volume: float = 0.25,
    controls: Any | None = None,
    block_frames: int = 1024,
    cancel: threading.Event | None = None,
    progress: Callable[[float], None] | None = None,
    synth_factory: Callable[..., Any] | None = None,
    effects_factory: Callable[[int], Any] | None = None,
    native_library_path: Path | None = None,
) -> RenderReport:
    import numpy as np

    if variant not in VARIANTS:
        raise ValueError(f"variant deve ser {VARIANTS}")
    notes, excluded = select_notes(model, mode, roles)
    if not notes:
        raise ValueError("nenhuma nota para renderizar neste recorte")
    report = RenderReport(variant=variant, fmt=fmt, sample_rate=sample_rate, channels=channels)
    report.notes_excluded = excluded
    report.notes_rendered = len(notes)
    report.roles = sorted({n.role for n in notes})
    from hardware_pulse.recording.midi_export import session_origin

    origin = session_origin(model, mode)
    tempo = TempoMap(model.tempo, origin)
    timeline = build_timeline(notes, mode, tempo, sample_rate)
    last_frame = timeline[-1][0]
    max_tail = int(TAIL_SECONDS * sample_rate)

    if synth_factory is None:
        from hardware_pulse.audio.synthesizer import FluidSynthPCM

        synth = FluidSynthPCM(sample_rate, Path(soundfont), native_library_path)
    else:
        synth = synth_factory(sample_rate, Path(soundfont))
    processor = None
    if variant == "processed":
        from hardware_pulse.audio.pcm import AudioControls, AudioFormat
        from hardware_pulse.audio.processor import PCMProcessor

        if effects_factory is None:
            from hardware_pulse.audio.effects import StatefulEffects

            effects = StatefulEffects(sample_rate)
        else:
            effects = effects_factory(sample_rate)
        processor = PCMProcessor(AudioFormat(sample_rate=sample_rate, channels=2), effects)
        controls = controls or AudioControls(master_volume=master_volume)
        report.approximations.append(
            "DSP offline com controles constantes (energia/tensão/brilho do instante da "
            "exportação); a cadeia ao vivo varia com a telemetria e não é reproduzida exatamente"
        )
    volume = min(1.0, max(0.0, float(master_volume)))
    writer = IncrementalWavWriter(output, sample_rate=sample_rate, channels=channels, fmt=fmt)
    writer.open()
    started = time.perf_counter()
    cursor = 0
    sequence = 0
    tail_written = 0

    def render(frames: int) -> float:
        nonlocal sequence
        raw = np.asarray(synth.render_s16(frames))
        if processor is not None:
            block = processor.process_s16(
                raw,
                frames,
                controls,
                sequence=sequence,
                generated_at_monotonic=time.monotonic(),
                synthesis_ms=0.0,
            )
            sequence += 1
            audio = np.frombuffer(block.block.data, dtype=np.float32).reshape(frames, 2)
        else:
            audio = (
                raw.astype(np.float32).reshape(frames, 2) / np.float32(32768.0) * np.float32(volume)
            )
        if channels == 1:
            audio = audio.mean(axis=1, keepdims=True)
        writer.write(audio)
        return float(np.max(np.abs(audio))) if audio.size else 0.0

    try:
        index = 0
        while index < len(timeline):
            if cancel is not None and cancel.is_set():
                raise RenderCancelled()
            frame = timeline[index][0]
            while cursor < frame:
                step = min(block_frames, frame - cursor)
                render(step)
                cursor += step
                if cancel is not None and cancel.is_set():
                    raise RenderCancelled()
            while index < len(timeline) and timeline[index][0] == frame:
                _, _, kind, ch, a, b = timeline[index]
                if kind == "program":
                    synth.select_channel_program(ch, a, b)
                elif kind == "cc":
                    synth.control_change(ch, a, b)
                elif kind == "bend":
                    synth.pitch_bend(ch, a)
                elif kind == "on":
                    synth.note_on(ch, a, b)
                else:
                    synth.note_off(ch, a)
                index += 1
            if progress is not None and last_frame:
                progress(min(0.99, cursor / last_frame))
        # Effect/release tail: render until silent or TAIL_SECONDS, never cut short.
        while tail_written < max_tail:
            if cancel is not None and cancel.is_set():
                raise RenderCancelled()
            peak = render(block_frames)
            tail_written += block_frames
            if peak < SILENCE_THRESHOLD and tail_written >= block_frames * 4:
                break
        writer.finalize()
    except BaseException:
        writer.discard()
        raise
    finally:
        try:
            synth.all_notes_off()
        finally:
            synth.shutdown()
    wall = time.perf_counter() - started
    snap = writer.snapshot()
    report.seconds = snap["seconds"]
    report.wall_seconds = round(wall, 3)
    report.speed_factor = round(snap["seconds"] / wall, 2) if wall > 0 else 0.0
    report.peak = snap["peak"]
    report.clipped_samples = snap["clipped_samples"]
    report.tail_seconds = round(tail_written / sample_rate, 3)
    if progress is not None:
        progress(1.0)
    return report
