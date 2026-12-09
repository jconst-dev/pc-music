"""Standard MIDI File (SMF) writer and a small reader, standard library only.

Times are absolute ticks (integers) at a fixed PPQ. Events are written in
order with delta times computed from absolute ticks, so rounding never
accumulates (no drift: every event is placed from its own absolute beat).

Supported: Type 0 and Type 1, note on/off, control change, program change,
pitch bend, meta events (track name, text, marker, tempo, time signature, key
signature, end of track). Running status is not used on write (larger files,
simpler and unambiguous); the reader accepts it.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

PPQ = 960

# Ordering of simultaneous events: metas first, then program/bank and
# controllers, note-offs before note-ons (a re-struck pitch is released first),
# pitch bend before the note it bends.
_ORDER = {
    "meta": 0,
    "program": 2,
    "control": 3,
    "pitch_bend": 4,
    "note_off": 5,
    "note_on": 6,
}


@dataclass(frozen=True, slots=True, order=True)
class TrackEvent:
    tick: int
    order: int
    kind: str = field(compare=False)
    data: bytes = field(compare=False)

    @staticmethod
    def make(tick: int, kind: str, data: bytes) -> TrackEvent:
        if tick < 0:
            raise ValueError("tick negativo")
        return TrackEvent(int(tick), _ORDER[kind], kind, data)


def _vlq(value: int) -> bytes:
    if value < 0:
        raise ValueError("delta negativo")
    buffer = [value & 0x7F]
    value >>= 7
    while value:
        buffer.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(buffer))


def _check(value: int, low: int, high: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} fora de {low}..{high}: {value!r}")
    return value


# ----------------------------------------------------------------- event builders


def note_on(tick: int, channel: int, pitch: int, velocity: int) -> TrackEvent:
    _check(channel, 0, 15, "canal")
    _check(pitch, 0, 127, "pitch")
    _check(velocity, 1, 127, "velocity")
    return TrackEvent.make(tick, "note_on", bytes((0x90 | channel, pitch, velocity)))


def note_off(tick: int, channel: int, pitch: int, velocity: int = 0) -> TrackEvent:
    _check(channel, 0, 15, "canal")
    _check(pitch, 0, 127, "pitch")
    return TrackEvent.make(tick, "note_off", bytes((0x80 | channel, pitch, velocity & 0x7F)))


def control_change(tick: int, channel: int, controller: int, value: int) -> TrackEvent:
    _check(channel, 0, 15, "canal")
    _check(controller, 0, 127, "controlador")
    _check(value, 0, 127, "valor CC")
    return TrackEvent.make(tick, "control", bytes((0xB0 | channel, controller, value)))


def program_change(tick: int, channel: int, program: int) -> TrackEvent:
    _check(channel, 0, 15, "canal")
    _check(program, 0, 127, "programa")
    return TrackEvent.make(tick, "program", bytes((0xC0 | channel, program)))


def pitch_bend(tick: int, channel: int, value: int) -> TrackEvent:
    """``value`` is signed (-8192..8191, 0 = centre)."""
    _check(channel, 0, 15, "canal")
    _check(value, -8192, 8191, "pitch bend")
    raw = value + 8192
    return TrackEvent.make(tick, "pitch_bend", bytes((0xE0 | channel, raw & 0x7F, raw >> 7)))


def _meta(tick: int, meta_type: int, payload: bytes) -> TrackEvent:
    return TrackEvent.make(tick, "meta", bytes((0xFF, meta_type)) + _vlq(len(payload)) + payload)


def _text(value: str) -> bytes:
    # SMF text meta events are ASCII by convention; readers differ on anything
    # else (latin-1 vs UTF-8), so accents are folded (seção -> secao). The
    # original text goes to the manifest. Bounded to 255 bytes.
    import unicodedata

    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore")
    return folded[:255]


def track_name(tick: int, name: str) -> TrackEvent:
    return _meta(tick, 0x03, _text(name))


def text(tick: int, value: str) -> TrackEvent:
    return _meta(tick, 0x01, _text(value))


def marker(tick: int, value: str) -> TrackEvent:
    return _meta(tick, 0x06, _text(value))


def tempo(tick: int, bpm: float) -> TrackEvent:
    if not 1.0 <= bpm <= 1000.0:
        raise ValueError(f"BPM inválido: {bpm}")
    microseconds = round(60_000_000 / bpm)
    return _meta(tick, 0x51, microseconds.to_bytes(3, "big"))


def time_signature(tick: int, numerator: int, denominator: int) -> TrackEvent:
    _check(numerator, 1, 255, "numerador")
    if denominator not in (1, 2, 4, 8, 16, 32, 64):
        raise ValueError(f"denominador inválido: {denominator}")
    power = denominator.bit_length() - 1
    # MIDI clocks per metronome click: quarter = 24; compound x/8 clicks on the
    # dotted quarter (36). 8 32nd notes per quarter.
    clocks = 36 if denominator == 8 and numerator % 3 == 0 and numerator > 3 else 24
    return _meta(tick, 0x58, bytes((numerator, power, clocks, 8)))


def key_signature(tick: int, sharps_flats: int, minor: bool) -> TrackEvent:
    _check(sharps_flats, -7, 7, "armadura")
    return _meta(tick, 0x59, struct.pack("bB", sharps_flats, 1 if minor else 0))


# ----------------------------------------------------------------- file writer


def encode_track(events: list[TrackEvent]) -> bytes:
    ordered = sorted(events)
    body = bytearray()
    previous = 0
    for event in ordered:
        body += _vlq(event.tick - previous)
        body += event.data
        previous = event.tick
    body += _vlq(0) + b"\xff\x2f\x00"  # end of track
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def encode_file(tracks: list[list[TrackEvent]], *, midi_type: int = 1, ppq: int = PPQ) -> bytes:
    if midi_type not in (0, 1):
        raise ValueError("Somente SMF tipo 0 e 1.")
    if midi_type == 0:
        merged = [event for track in tracks for event in track]
        tracks = [merged]
    if not tracks:
        raise ValueError("Arquivo MIDI sem trilhas.")
    header = b"MThd" + struct.pack(">IHHH", 6, midi_type, len(tracks), ppq)
    return header + b"".join(encode_track(track) for track in tracks)


# ----------------------------------------------------------------- reader


@dataclass(slots=True)
class ReadEvent:
    tick: int
    kind: str
    channel: int | None = None
    a: int | None = None
    b: int | None = None
    meta_type: int | None = None
    payload: bytes = b""


@dataclass(slots=True)
class ReadFile:
    midi_type: int
    ppq: int
    tracks: list[list[ReadEvent]]


def decode_file(data: bytes) -> ReadFile:
    """Parse an SMF (used for round-trip checks and re-export validation)."""
    if data[:4] != b"MThd":
        raise ValueError("Cabeçalho MThd ausente.")
    length, midi_type, count, ppq = struct.unpack(">IHHH", data[4:14])
    if ppq & 0x8000:
        raise ValueError("Divisão SMPTE não suportada.")
    position = 8 + length
    tracks: list[list[ReadEvent]] = []
    for _ in range(count):
        if data[position : position + 4] != b"MTrk":
            raise ValueError("Bloco MTrk ausente.")
        (size,) = struct.unpack(">I", data[position + 4 : position + 8])
        start = position + 8
        end = start + size
        if end > len(data):
            raise ValueError("Trilha truncada.")
        tracks.append(_decode_track(data[start:end]))
        position = end
    return ReadFile(midi_type, ppq, tracks)


def _read_vlq(data: bytes, index: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        byte = data[index]
        index += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, index
    raise ValueError("VLQ inválido.")


def _decode_track(data: bytes) -> list[ReadEvent]:
    events: list[ReadEvent] = []
    index = 0
    tick = 0
    status = 0
    ended = False
    while index < len(data):
        delta, index = _read_vlq(data, index)
        tick += delta
        first = data[index]
        if first & 0x80:
            status = first
            index += 1
        elif not status:
            raise ValueError("Running status sem status anterior.")
        if status == 0xFF:
            meta_type = data[index]
            length, index = _read_vlq(data, index + 1)
            payload = data[index : index + length]
            index += length
            if meta_type == 0x2F:
                ended = True
                events.append(ReadEvent(tick, "end_of_track", meta_type=meta_type))
                break
            events.append(ReadEvent(tick, "meta", meta_type=meta_type, payload=payload))
            continue
        if status in (0xF0, 0xF7):
            length, index = _read_vlq(data, index)
            index += length
            continue
        kind_bits = status & 0xF0
        channel = status & 0x0F
        if kind_bits in (0xC0, 0xD0):
            a = data[index]
            index += 1
            kind = "program" if kind_bits == 0xC0 else "aftertouch"
            events.append(ReadEvent(tick, kind, channel, a))
            continue
        a, b = data[index], data[index + 1]
        index += 2
        if kind_bits == 0x90 and b == 0:
            kind = "note_off"
        else:
            kind = {
                0x80: "note_off",
                0x90: "note_on",
                0xA0: "poly_aftertouch",
                0xB0: "control",
                0xE0: "pitch_bend",
            }[kind_bits]
        events.append(ReadEvent(tick, kind, channel, a, b))
    if not ended:
        raise ValueError("Trilha sem End of Track.")
    return events
