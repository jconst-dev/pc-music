from hardware_pulse.music.composer_engine import ComposerEngine
from hardware_pulse.music.theory import build_chord


def test_existing_composer_voicings_fit_theory_structures_without_replacement() -> None:
    composer = ComposerEngine(seed=123)
    structures = {
        "Cmaj9": build_chord("C", "maj7", extensions=(9,)),
        "Am9": build_chord("A", "m7", extensions=(9,)),
        "Dm9": build_chord("D", "m7", extensions=(9,)),
        "Dm11": build_chord("D", "m7", extensions=(11,)),
        "G13": build_chord("G", "dominant7", extensions=(13,)),
        "Fmaj7": build_chord("F", "maj7"),
        "Bb13": build_chord("Bb", "dominant7", extensions=(13,)),
        "A7alt": build_chord("A", "dominant7", alterations=("b9", "#5")),
        "G7b13": build_chord("G", "dominant7", alterations=("b13",)),
        "Ebdim7": build_chord("Eb", "diminished7"),
        "Abmaj7": build_chord("Ab", "maj7"),
        "Dbmaj7": build_chord("Db", "maj7"),
        "Gm7b5": build_chord("G", "half_diminished7"),
        "C7alt": build_chord("C", "dominant7", alterations=("b9", "#9")),
    }

    referenced = {chord_name for progression in composer.progressions for chord_name in progression}
    assert referenced == set(structures) == set(composer.chord_notes)
    for chord_name, pitches in composer.chord_notes.items():
        assert set(pitch % 12 for pitch in pitches) <= structures[chord_name].pitch_classes

    # The existing table and event sequence remain the source of playback behavior in Phase 6.
    assert composer.chord_notes["Cmaj9"] == (48, 60, 64, 67, 71, 74)
    first_events = composer.get_next_step(0)
    assert composer.current_chord == "Cmaj9"
    assert tuple(event.start_beat for event in first_events) == (0, 0, 0.015, 0.03, 0.045, 0)
