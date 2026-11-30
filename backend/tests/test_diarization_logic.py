import pytest
from backend.app.services.diarization_service import (
    align_segments,
    merge_adjacent,
    vote_roles,
    segments_to_transcript,
)


def test_align_segments_perfect_and_partial_overlap():
    whisper_segs = [
        {"id": "w-1", "start": 0.0, "end": 2.0, "text": "Hello doctor."},
        {"id": "w-2", "start": 2.2, "end": 5.0, "text": "Hello, what brings you in?"},
    ]
    turns = [
        {"start": 0.0, "end": 2.0, "speaker": "SPEAKER_01"},
        {"start": 2.0, "end": 6.0, "speaker": "SPEAKER_00"},
    ]
    aligned = align_segments(whisper_segs, turns)
    assert len(aligned) == 2
    assert aligned[0]["speaker_label"] == "SPEAKER_01"
    assert aligned[1]["speaker_label"] == "SPEAKER_00"


def test_align_segments_zero_overlap_near_and_far():
    whisper_segs = [
        # Nearest turn is at 1.0 -> gap = 0.2s <= max_gap (0.5s)
        {"id": "w-1", "start": 0.0, "end": 0.8, "text": "Quick intro."},
        # Nearest turn ended at 3.0 -> gap = 1.0s > max_gap (0.5s)
        {"id": "w-2", "start": 4.0, "end": 5.0, "text": "Distant comment."},
    ]
    turns = [
        {"start": 1.0, "end": 3.0, "speaker": "SPEAKER_00"},
    ]
    aligned = align_segments(whisper_segs, turns, max_gap=0.5)
    assert aligned[0]["speaker_label"] == "SPEAKER_00"
    assert aligned[1]["speaker_label"] == "unknown"


def test_align_segments_overlapping_speech_picks_maximal_overlap():
    whisper_seg = [{"id": "w-1", "start": 1.0, "end": 4.0, "text": "Overlapping conversation."}]
    turns = [
        {"start": 0.5, "end": 2.0, "speaker": "SPEAKER_00"},  # overlap = 1.0s (1.0 to 2.0)
        {"start": 1.5, "end": 4.5, "speaker": "SPEAKER_01"},  # overlap = 2.5s (1.0 to 4.0)
    ]
    aligned = align_segments(whisper_seg, turns)
    assert aligned[0]["speaker_label"] == "SPEAKER_01"


def test_merge_adjacent_consecutive_same_speaker():
    segments = [
        {"id": "s-1", "start": 0.0, "end": 2.0, "speaker_label": "SPEAKER_00", "role": "doctor", "text": "Hello."},
        {"id": "s-2", "start": 2.4, "end": 4.0, "speaker_label": "SPEAKER_00", "role": "doctor", "text": "How are you?"},
        {"id": "s-3", "start": 4.5, "end": 6.0, "speaker_label": "SPEAKER_01", "role": "patient", "text": "I have fever."},
    ]
    merged = merge_adjacent(segments, max_gap=1.0)
    assert len(merged) == 2
    assert merged[0]["start"] == 0.0
    assert merged[0]["end"] == 4.0
    assert merged[0]["text"] == "Hello. How are you?"
    assert merged[0]["role"] == "doctor"
    assert merged[1]["text"] == "I have fever."


def test_merge_adjacent_gap_exceeds_max_gap():
    segments = [
        {"id": "s-1", "start": 0.0, "end": 2.0, "speaker_label": "SPEAKER_00", "role": "doctor", "text": "Part one."},
        {"id": "s-2", "start": 3.5, "end": 5.0, "speaker_label": "SPEAKER_00", "role": "doctor", "text": "Part two."},
    ]
    # Gap is 1.5s > max_gap 1.0s -> do not merge
    merged = merge_adjacent(segments, max_gap=1.0)
    assert len(merged) == 2


def test_vote_roles_clear_margin_and_one_speaker():
    # 2 speakers with clear roles
    segs = [
        {"start": 0.0, "end": 10.0, "speaker_label": "S0", "role": "doctor"},
        {"start": 10.0, "end": 12.0, "speaker_label": "S0", "role": "unknown"},
        {"start": 12.0, "end": 20.0, "speaker_label": "S1", "role": "patient"},
    ]
    role_map, conf, warnings = vote_roles(segs, ["S0", "S1"])
    assert role_map["S0"] == "doctor"
    assert role_map["S1"] == "patient"
    assert conf > 0.7
    assert len(warnings) == 0

    # One speaker only audio
    single_segs = [
        {"start": 0.0, "end": 10.0, "speaker_label": "S0", "role": "doctor"},
    ]
    role_map_single, conf_single, warn_single = vote_roles(single_segs, ["S0"])
    assert role_map_single["S0"] == "doctor"
    assert any("one speaker" in w.lower() for w in warn_single)


def test_vote_roles_ambiguity_and_tie_marks_unknown():
    # Both clusters majority role is "doctor" -> ambiguous / conflict!
    conflicting_segs = [
        {"start": 0.0, "end": 10.0, "speaker_label": "S0", "role": "doctor"},
        {"start": 10.0, "end": 20.0, "speaker_label": "S1", "role": "doctor"},
    ]
    role_map, conf, warnings = vote_roles(conflicting_segs, ["S0", "S1"])
    assert role_map["S0"] == "unknown"
    assert role_map["S1"] == "unknown"
    assert any("ambiguous" in w.lower() or "margin" in w.lower() or "conflict" in w.lower() for w in warnings)

    # Tie within cluster (5s doctor, 5s patient)
    tie_segs = [
        {"start": 0.0, "end": 5.0, "speaker_label": "S0", "role": "doctor"},
        {"start": 5.0, "end": 10.0, "speaker_label": "S0", "role": "patient"},
        {"start": 10.0, "end": 20.0, "speaker_label": "S1", "role": "patient"},
    ]
    role_map_tie, conf_tie, warn_tie = vote_roles(tie_segs, ["S0", "S1"])
    assert role_map_tie["S0"] == "unknown"


def test_segments_to_transcript():
    segs = [
        {"role": "doctor", "text": "Good morning."},
        {"role": "patient", "text": "I feel unwell."},
        {"role": "unknown", "text": "Can you hear me?"},
    ]
    transcript = segments_to_transcript(segs)
    assert transcript == "Doctor: Good morning.\nPatient: I feel unwell.\nSpeaker: Can you hear me?"
