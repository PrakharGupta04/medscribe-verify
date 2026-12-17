import pytest
from backend.app.services.diarization_service import build_label_units


def test_build_label_units_empty():
    assert build_label_units([]) == []


def test_build_label_units_no_merge_when_long_enough():
    segments = [
        {"id": "seg-1", "start": 0.0, "end": 2.0, "text": "What brings you in today?"},
        {"id": "seg-2", "start": 2.5, "end": 5.0, "text": "I have had a high fever for three days."},
        {"id": "seg-3", "start": 5.2, "end": 7.0, "text": "Please take paracetamol 500mg twice daily."},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 3
    assert units[0]["segment_ids"] == ["seg-1"]
    assert units[1]["segment_ids"] == ["seg-2"]
    assert units[2]["segment_ids"] == ["seg-3"]
    assert units[0]["segment_indices"] == [0]
    assert units[1]["segment_indices"] == [1]
    assert units[2]["segment_indices"] == [2]


def test_build_label_units_merge_one_word_fragments():
    # 1-word fragments that are short in duration and close together merge into one unit
    segments = [
        {"id": "seg-1", "start": 0.0, "end": 0.3, "text": "Haan"},
        {"id": "seg-2", "start": 0.4, "end": 0.7, "text": "ji"},
        {"id": "seg-3", "start": 0.8, "end": 1.2, "text": "suniye"},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 1
    assert units[0]["segment_ids"] == ["seg-1", "seg-2", "seg-3"]
    assert units[0]["segment_indices"] == [0, 1, 2]
    assert units[0]["text"] == "Haan ji suniye"
    assert units[0]["start"] == 0.0
    assert units[0]["end"] == 1.2


def test_build_label_units_merge_short_fragments_until_not_tiny():
    # seg-1 is 1 word, 0.4s -> merges with seg-2 (2 words, 0.4s, gap 0.2s)
    # Merged unit is 3 words, 1.0s (not tiny anymore) -> seg-3 starts a new unit
    segments = [
        {"id": "seg-1", "start": 0.0, "end": 0.4, "text": "Haan"},
        {"id": "seg-2", "start": 0.6, "end": 1.0, "text": "doctor sahab"},
        {"id": "seg-3", "start": 1.2, "end": 2.8, "text": "mujhe bukhar hai"},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 2
    assert units[0]["segment_ids"] == ["seg-1", "seg-2"]
    assert units[0]["segment_indices"] == [0, 1]
    assert units[0]["text"] == "Haan doctor sahab"
    assert units[0]["start"] == 0.0
    assert units[0]["end"] == 1.0

    assert units[1]["segment_ids"] == ["seg-3"]
    assert units[1]["segment_indices"] == [2]
    assert units[1]["text"] == "mujhe bukhar hai"
    assert units[1]["start"] == 1.2
    assert units[1]["end"] == 2.8


def test_build_label_units_no_merge_across_large_gap():
    segments = [
        {"id": "seg-1", "start": 0.0, "end": 0.4, "text": "Haan"},
        # Gap = 3.0 - 0.4 = 2.6s > max_gap 1.5s
        {"id": "seg-2", "start": 3.0, "end": 4.5, "text": "paracetamol liya tha"},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 2
    assert units[0]["segment_ids"] == ["seg-1"]
    assert units[1]["segment_ids"] == ["seg-2"]


def test_build_label_units_no_merge_without_timestamps():
    # Segments without timestamps should not merge
    segments = [
        {"text": "Haan"},
        {"text": "doctor sahab"},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 2
    assert units[0]["text"] == "Haan"
    assert units[1]["text"] == "doctor sahab"


def test_build_label_units_fan_out():
    segments = [
        {"id": "seg-1", "start": 0.0, "end": 0.4, "text": "Haan"},
        {"id": "seg-2", "start": 0.5, "end": 2.0, "text": "sar mein dard hai"},
        {"id": "seg-3", "start": 3.0, "end": 5.0, "text": "Kab se dard ho raha hai?"},
    ]
    units = build_label_units(segments, min_words=3, min_seconds=1.0, max_gap=1.5)
    assert len(units) == 2

    # Simulated LLM unit role labeling
    unit_roles = ["patient", "doctor"]

    # Fan out
    roles = ["unknown"] * len(segments)
    for u, role in zip(units, unit_roles):
        for idx in u["segment_indices"]:
            roles[idx] = role

    assert roles == ["patient", "patient", "doctor"]
