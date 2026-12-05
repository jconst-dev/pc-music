import pytest

from hardware_pulse.music.composer_engine import ComposerEngine

EXPECTED_CHORD_CONTENT = {
    "Cmaj9": ({0, 2, 4, 7, 11}, {0, 2, 4, 7, 11}),
    "Am9": ({9, 0, 4, 7, 11}, {0, 2, 4, 7, 9, 11}),
    "Dm9": ({2, 4, 5, 9, 0}, {0, 2, 4, 5, 7, 9}),
    "Dm11": ({2, 4, 5, 0, 7}, {0, 2, 4, 5, 7, 9}),
    "G13": ({7, 11, 5, 4}, {0, 2, 4, 5, 7, 9, 11}),
    "Fmaj7": ({5, 9, 0, 4}, {0, 2, 4, 5, 7, 9, 11}),
    "Bb13": ({10, 2, 8, 7}, {0, 2, 3, 5, 7, 8, 10}),
    "A7alt": ({9, 1, 7, 5, 10}, {0, 1, 3, 5, 7, 9, 10}),
    "G7b13": ({7, 11, 5, 3}, {0, 2, 3, 5, 7, 9, 11}),
    "Ebdim7": ({3, 6, 9, 0}, {0, 3, 6, 9}),
    "Abmaj7": ({8, 0, 3, 7}, {0, 3, 7, 8}),
    "Dbmaj7": ({1, 5, 8, 0}, {0, 1, 5, 8}),
    "Gm7b5": ({7, 10, 1, 5}, {1, 5, 7, 10}),
    "C7alt": ({0, 1, 3, 4, 10}, {0, 1, 3, 4, 6, 8, 10}),
}


def test_every_progression_references_defined_chords_with_valid_voicings() -> None:
    composer = ComposerEngine(seed=17)
    referenced = {chord for progression in composer.progressions for chord in progression}

    assert referenced == set(composer.chord_notes) == set(EXPECTED_CHORD_CONTENT)

    for progression_index, progression in enumerate(composer.progressions):
        composer = ComposerEngine(seed=17)
        composer.current_prog_index = progression_index
        composer.current_chord = progression[0]
        for chord_index, chord_name in enumerate(progression):
            composer.get_next_step(0)
            assert composer.current_chord == chord_name

            pitches = composer.chord_notes[chord_name]
            required, allowed = EXPECTED_CHORD_CONTENT[chord_name]
            pitch_classes = {pitch % 12 for pitch in pitches}
            assert required <= pitch_classes
            assert pitch_classes <= allowed
            assert all(0 <= pitch <= 127 for pitch in pitches)

            for step_index in range(1, 16):
                events = composer.get_next_step(step_index)
                assert all(0 <= event.pitch <= 127 for event in events)
                assert all(1 <= event.velocity <= 127 for event in events)
                assert all(event.duration_beats > 0 for event in events)


def test_initial_composition_state_is_valid_before_any_step() -> None:
    composer = ComposerEngine(seed=9)
    snapshot = composer.get_state_snapshot()

    assert composer.current_chord == "Cmaj9"
    assert snapshot.current_chord == "Cmaj9"
    assert snapshot.state == "IDLE"
    assert snapshot.section == "INTRO"
    assert snapshot.steps_emitted == 0
    assert snapshot.steps_skipped == 0
    assert snapshot.steps_processed == 0
    assert snapshot.beats_completed == 0
    assert snapshot.measures_completed == 0
    assert snapshot.cycles_completed == 0
    assert snapshot.next_step_index == 0
    assert snapshot.next_beat_position == 0


def test_first_measure_uses_first_chord_and_transition_occurs_on_next_bar() -> None:
    composer = ComposerEngine(seed=11)

    first_step = composer.get_next_step(0)
    assert composer.current_chord == "Cmaj9"
    assert min(event.start_beat for event in first_step) == 0

    for step_index in range(1, 16):
        composer.get_next_step(step_index)
    after_first_bar = composer.get_state_snapshot()
    assert after_first_bar.measures_completed == 1
    assert after_first_bar.beats_completed == 4
    assert after_first_bar.current_chord == "Cmaj9"

    composer.get_next_step(0)
    assert composer.current_chord == "Am9"
    assert composer.get_state_snapshot().chord_index == 1


def test_step_order_is_checked_and_measure_and_cycle_counters_are_explicit() -> None:
    composer = ComposerEngine(seed=7)
    with pytest.raises(ValueError, match="fora de sequência"):
        composer.get_next_step(1)

    composer.skip_steps(64)
    snapshot = composer.get_state_snapshot()
    assert snapshot.steps_emitted == 0
    assert snapshot.steps_skipped == 64
    assert snapshot.steps_processed == 64
    assert snapshot.beats_completed == 16
    assert snapshot.measures_completed == 4
    assert snapshot.cycles_completed == 1
    assert snapshot.next_step_index == 0
    assert composer.get_next_step(0)


def test_same_seed_produces_identical_event_sequences_and_state() -> None:
    def render(seed: int):
        composer = ComposerEngine(seed=seed)
        result = []
        for absolute_step in range(80):
            result.extend(composer.get_next_step(absolute_step % 16))
        return result, composer.get_state_snapshot()

    events_a, state_a = render(321)
    events_b, state_b = render(321)

    assert events_a == events_b
    assert state_a == state_b


def test_skip_steps_advances_measure_without_creating_events() -> None:
    composer = ComposerEngine(seed=4)

    composer.skip_steps(17)

    snapshot = composer.get_state_snapshot()
    assert snapshot.steps_emitted == 0
    assert snapshot.steps_skipped == 17
    assert snapshot.steps_processed == 17
    assert snapshot.measures_completed == 1
    assert snapshot.next_step_index == 1
    assert snapshot.current_chord == "Am9"


def test_each_instrument_emits_notes_with_explicit_positive_durations() -> None:
    composer = ComposerEngine(seed=18)
    composer.section = "GROOVE"
    events = []
    for step_index in range(16):
        events.extend(composer.get_next_step(step_index))

    assert {event.instrument for event in events} == {"keys", "pad", "bass", "lead", "drums"}
    assert all(event.duration_beats > 0 for event in events)
