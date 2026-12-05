from hardware_pulse.music.theory import (
    CounterpointRuleSet,
    KeyContext,
    Modulation,
    MotionType,
    Note,
    VoiceLeadingWeights,
    VoiceRange,
    analyze_counterpoint,
    build_chord,
    compare_keys,
    generate_voicings,
    modulation_from_pivot,
    motion_type,
    nearby_keys,
    score_voice_leading,
)


def test_voice_leading_scoring_explains_movement_common_tones_and_crossing() -> None:
    score = score_voice_leading((60, 64, 67), (62, 65, 69))
    crossed = score_voice_leading((60, 64, 67), (69, 65, 62))

    assert score.movement_semitones == 5
    assert score.common_tones == 0
    assert score.crossings == 0
    assert crossed.crossings == 2
    assert len(score.explanation) == 6
    assert crossed.crossings == 2


def test_voicing_search_is_bounded_deterministic_and_respects_ranges() -> None:
    chord = build_chord("G", "dominant7")
    ranges = (VoiceRange(40, 55), VoiceRange(55, 67), VoiceRange(60, 74), VoiceRange(67, 84))
    previous = (43, 59, 62, 67)

    first = generate_voicings(
        chord, ranges, previous=previous, max_candidates=8, max_search_nodes=5000
    )
    second = generate_voicings(
        chord, ranges, previous=previous, max_candidates=8, max_search_nodes=5000
    )

    assert first == second
    assert 0 < len(first) <= 8
    assert all(
        all(
            voice_range.low_midi <= pitch <= voice_range.high_midi
            for pitch, voice_range in zip(candidate.pitches, ranges, strict=True)
        )
        for candidate in first
    )
    assert all(
        pitch % 12 in chord.pitch_classes for candidate in first for pitch in candidate.pitches
    )


def test_voice_leading_weights_and_tendency_rules_are_configurable() -> None:
    resolved = score_voice_leading((60, 71), (60, 72), tendency_resolutions=((11, 0),))
    unresolved = score_voice_leading(
        (60, 71),
        (60, 71),
        weights=VoiceLeadingWeights(tendency_failure=20),
        tendency_resolutions=((11, 0),),
    )

    assert resolved.unresolved_tendencies == 0
    assert unresolved.unresolved_tendencies == 1
    assert resolved.total < unresolved.total


def test_key_comparison_finds_common_tones_pivots_and_fifth_proximity() -> None:
    c_major = KeyContext(Note.parse("C"), "major")
    g_major = KeyContext(Note.parse("G"), "major")
    comparison = compare_keys(c_major, g_major)

    assert comparison.circle_distance == 1
    assert len(comparison.common_tones) == 6
    assert comparison.pivot_chords
    assert (
        nearby_keys(c_major, (g_major, KeyContext(Note.parse("F#"), "major")), limit=1)[
            0
        ].circle_distance
        == 1
    )
    modulation = modulation_from_pivot(c_major, g_major, comparison.pivot_chords[0])
    assert isinstance(modulation, Modulation)
    assert modulation.pivot is not None


def test_motion_types_and_consonance_are_descriptive() -> None:
    assert motion_type(60, 67, 62, 69) == MotionType.PARALLEL
    assert motion_type(60, 67, 62, 70) == MotionType.SIMILAR
    assert motion_type(60, 67, 62, 69 - 4) == MotionType.CONTRARY
    assert motion_type(60, 67, 60, 69) == MotionType.OBLIQUE


def test_counterpoint_rules_are_optional_and_detect_configured_patterns() -> None:
    lines = ((60, 62), (67, 69))
    free_report = analyze_counterpoint(lines)
    strict_report = analyze_counterpoint(
        lines,
        names=("bass", "soprano"),
        rules=CounterpointRuleSet(avoid_parallel_perfect_intervals=True),
    )
    crossing = analyze_counterpoint(
        ((67, 69), (60, 62)),
        rules=CounterpointRuleSet(reject_voice_crossing=True),
    )

    assert free_report.passes_configured_rules
    assert any(issue.code == "parallel_perfect" for issue in strict_report.issues)
    assert any(issue.code == "voice_crossing" for issue in crossing.issues)
