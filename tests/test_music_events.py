import math

import pytest

from hardware_pulse.music.events import (
    CHANNEL_FOR_INSTRUMENT,
    MAX_EVENT_DURATION_BEATS,
    MusicalEvent,
)


@pytest.mark.parametrize("pitch", [-1, 128, True, 60.0])
def test_musical_event_rejects_invalid_pitch(pitch) -> None:
    with pytest.raises(ValueError, match="pitch"):
        MusicalEvent("event", "keys", pitch, 100, 0, 1)


@pytest.mark.parametrize("velocity", [0, 128, True, 60.0])
def test_musical_event_rejects_invalid_velocity(velocity) -> None:
    with pytest.raises(ValueError, match="velocity"):
        MusicalEvent("event", "keys", 60, velocity, 0, 1)


@pytest.mark.parametrize(
    "duration", [0, -1, math.inf, math.nan, True, "1", MAX_EVENT_DURATION_BEATS + 0.1]
)
def test_musical_event_rejects_invalid_duration(duration) -> None:
    with pytest.raises(ValueError, match="duration_beats"):
        MusicalEvent("event", "keys", 60, 100, 0, duration)


@pytest.mark.parametrize("start", [-1, math.inf, math.nan, True, "0"])
def test_musical_event_rejects_invalid_start(start) -> None:
    with pytest.raises(ValueError, match="start_beat"):
        MusicalEvent("event", "keys", 60, 100, start, 1)


def test_musical_event_validates_instrument_and_assigns_existing_midi_channel() -> None:
    with pytest.raises(ValueError, match="Instrumento desconhecido"):
        MusicalEvent("event", "unknown", 60, 100, 0, 1)

    drum = MusicalEvent("drum", "drums", 36, 100, 0, 0.25)

    assert drum.channel == 9
    assert set(CHANNEL_FOR_INSTRUMENT.values()) <= set(range(16))
    assert drum.end_beat == 0.25
    assert MusicalEvent("long", "keys", 60, 100, 0, MAX_EVENT_DURATION_BEATS)


def test_musical_event_requires_nonempty_id() -> None:
    with pytest.raises(ValueError, match="event_id"):
        MusicalEvent(" ", "keys", 60, 100, 0, 1)

    with pytest.raises(ValueError, match="event_id"):
        MusicalEvent(None, "keys", 60, 100, 0, 1)


def test_dynamic_instrument_event_requires_and_validates_explicit_midi_channel() -> None:
    event = MusicalEvent(
        "orchestrated",
        "gm:028",
        60,
        96,
        0.0,
        1.0,
        channel=4,
        role="lead",
        program_index_0_based=28,
    )
    assert event.channel == 4
    assert event.role == "lead"
    assert event.program_index_0_based == 28
    with pytest.raises(ValueError, match="Instrumento desconhecido"):
        MusicalEvent("no-channel", "gm:028", 60, 96, 0.0, 1.0)
    with pytest.raises(ValueError, match="Canal MIDI inválido"):
        MusicalEvent("bad-channel", "gm:028", 60, 96, 0.0, 1.0, channel=16)
